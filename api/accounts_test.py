from __future__ import annotations

import unittest
from unittest.mock import patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

import api.accounts as accounts_api
from api.accounts import _account_for_api
from services.openai_api_key_service import OpenAIRateLimitError


class AccountApiSerializationTest(unittest.TestCase):
    def test_hides_browser_and_oauth_session_material(self) -> None:
        item = _account_for_api({
            "access_token": "displayed-admin-token",
            "cookie_header": "__Secure-next-auth.session-token=secret",
            "session_token": "session-secret",
            "refresh_token": "refresh-secret",
            "id_token": "id-secret",
            "status": "正常",
        })

        self.assertEqual(item["access_token"], "displayed-admin-token")
        self.assertNotIn("cookie_header", item)
        self.assertNotIn("session_token", item)
        self.assertNotIn("refresh_token", item)
        self.assertNotIn("id_token", item)

class RechargeInfoApiTest(unittest.TestCase):
    def test_successful_billing_check_is_saved_on_the_account(self) -> None:
        app = FastAPI()
        app.include_router(accounts_api.create_router())
        client = TestClient(app)
        account = {"access_token": "account-token", "account_id": "chatgpt-account"}
        result = {
            "latest_subscription": {
                "paid_at": "2026-12-10T08:00:00Z",
                "product": "ChatGPT Plus",
                "plan": "chatgptplus",
                "amount_text": "USD 20.00",
                "status": "paid",
            },
            "latest_credit": None,
            "checked_at": "2026-12-18T03:00:00+00:00",
        }
        with patch.object(accounts_api, "require_admin"), patch.object(
            accounts_api.account_service, "get_account", return_value=account
        ), patch.object(
            accounts_api.account_service, "refresh_access_token", return_value="account-token"
        ), patch.object(
            accounts_api.openai_billing_service, "query", return_value=result
        ), patch.object(
            accounts_api.account_service, "update_account", return_value={**account, "recharge_info": result}
        ) as update_account:
            response = client.post("/api/accounts/recharge-info", json={"access_token": "account-token"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), result)
        update_account.assert_called_once_with("account-token", {"recharge_info": result}, True)


class AutoExtractRequirementTest(unittest.TestCase):
    def setUp(self) -> None:
        app = FastAPI()
        app.include_router(accounts_api.create_router())
        self.client = TestClient(app)
        self.account = {"email": "person@example.test", "access_token": "account-token"}

    def test_summary_hides_invalid_auto_extract_flag(self) -> None:
        summary = accounts_api.openai_api_key_service.summary({"auto_extract": True})
        self.assertFalse(summary["auto_extract"])
        self.assertFalse(summary["has_platform_credentials"])

    def test_auto_endpoint_rejects_missing_platform_credentials(self) -> None:
        with patch.object(accounts_api, "require_admin"), patch.object(
            accounts_api.account_service, "get_account", return_value=self.account
        ), patch.object(accounts_api.openai_api_key_service, "_record", return_value={}), patch.object(
            accounts_api.openai_api_key_service, "_update"
        ) as update:
            response = self.client.post(
                "/api/accounts/openai-api-key/auto",
                json={"access_token": "account-token", "enabled": True},
            )

        self.assertEqual(response.status_code, 400)
        self.assertIn("请先无头登录", response.json()["detail"]["error"])
        update.assert_not_called()

    def test_scheduler_disables_invalid_auto_extract_flag(self) -> None:
        with patch.object(
            accounts_api.account_service, "list_accounts", return_value=[self.account]
        ), patch.object(
            accounts_api.openai_api_key_service, "_record", return_value={"auto_extract": True}
        ), patch.object(accounts_api.openai_api_key_service, "_update") as update:
            counts = accounts_api.openai_api_key_service.run_auto_once()

        self.assertEqual(counts["skipped"], 1)
        self.assertEqual(counts["errors"], 0)
        self.assertEqual(update.call_args.args[1]["auto_extract"], False)

    def test_scheduler_refreshes_balance_without_auto_key_extraction(self) -> None:
        record = {"platform_refresh_token": "platform-refresh", "auto_extract": False}
        with patch.object(
            accounts_api.account_service, "list_accounts", return_value=[self.account]
        ), patch.object(
            accounts_api.openai_api_key_service, "_record", return_value=record
        ), patch.object(
            accounts_api.openai_api_key_service, "refresh", return_value={"created": False}
        ) as refresh, patch.object(
            accounts_api.openai_api_key_service, "extract"
        ) as extract:
            counts = accounts_api.openai_api_key_service.run_auto_once()

        self.assertEqual(counts["checked"], 1)
        self.assertEqual(counts["errors"], 0)
        refresh.assert_called_once_with(self.account)
        extract.assert_not_called()

    def test_scheduler_still_extracts_key_when_explicitly_enabled(self) -> None:
        record = {"platform_refresh_token": "platform-refresh", "auto_extract": True}
        with patch.object(
            accounts_api.account_service, "list_accounts", return_value=[self.account]
        ), patch.object(
            accounts_api.openai_api_key_service, "_record", return_value=record
        ), patch.object(
            accounts_api.openai_api_key_service, "extract", return_value={"created": True}
        ) as extract, patch.object(
            accounts_api.openai_api_key_service, "refresh"
        ) as refresh:
            counts = accounts_api.openai_api_key_service.run_auto_once()

        self.assertEqual(counts["checked"], 1)
        self.assertEqual(counts["created"], 1)
        extract.assert_called_once_with(self.account)
        refresh.assert_not_called()
    def test_scheduler_stops_after_rate_limit(self) -> None:
        rows = [self.account, {"email": "second@example.test", "access_token": "second-token"}]
        with patch.object(
            accounts_api.account_service, "list_accounts", return_value=rows
        ), patch.object(
            accounts_api.openai_api_key_service, "_record",
            side_effect=[{"platform_refresh_token": "one"}, {"platform_refresh_token": "two"}]
        ), patch.object(
            accounts_api.openai_api_key_service, "refresh",
            side_effect=OpenAIRateLimitError("API 余额读取失败", 120)
        ) as refresh:
            counts = accounts_api.openai_api_key_service.run_auto_once()

        self.assertEqual(counts["checked"], 1)
        self.assertEqual(counts["errors"], 1)
        refresh.assert_called_once_with(self.account)


class HeadlessReauthorizeTest(unittest.TestCase):
    def test_updates_existing_account_without_persisting_login_password(self) -> None:
        existing = {
            "email": "person@example.test",
            "access_token": "old-token",
            "account_id": "old-account",
            "group_id": "saved-group",
            "type": "Plus",
        }
        login_result = {
            "ok": True,
            "email": "person@example.test",
            "access_token": "new-token",
            "account_id": "new-account",
            "plan": "Pro",
            "platform_access_token": "platform-access",
            "platform_refresh_token": "platform-refresh",
            "platform_id_token": "platform-id",
            "session_token": "browser-session",
            "cookie_header": "browser-cookies",
            "login_ip": "192.0.2.10",
            "login_socks5": "127.0.0.1:1080",
            "login_ip_source": "login_proxy_probe",
            "login_network_at": "2030-01-01T00:00:00+00:00",
        }
        with patch.object(accounts_api, "_run_batch_login", return_value={"results": [login_result]}) as run_login, patch.object(
            accounts_api.account_service, "add_account_items", return_value={"added": 1}
        ) as add_items, patch.object(
            accounts_api.account_service, "delete_accounts", return_value={"removed": 1}
        ) as delete_accounts, patch.object(
            accounts_api.account_service, "get_account", return_value={**existing, **login_result}
        ), patch.object(
            accounts_api.openai_api_key_service, "import_credentials"
        ) as import_credentials:
            updated = accounts_api._headless_reauthorize(existing, accounts_api.AccountAPIKeyRequest(
                access_token="old-token", password="one-time-password", totp_secret="ONE-TIME-TOTP"
            ))

        self.assertEqual(updated["access_token"], "new-token")
        saved = add_items.call_args.args[0][0]
        self.assertEqual(saved["group_id"], "saved-group")
        self.assertEqual(saved["access_token"], "new-token")
        self.assertEqual(saved["account_id"], "new-account")
        self.assertNotIn("password", saved)
        self.assertNotIn("totp_secret", saved)
        self.assertNotIn("platform_access_token", saved)
        delete_accounts.assert_called_once_with(["old-token"], return_items=False, archive=False)
        self.assertEqual(import_credentials.call_args.args[0]["platform_refresh_token"], "platform-refresh")
        self.assertEqual(run_login.call_args.args[0].accounts[0].password, "one-time-password")

    def test_missing_platform_authorization_does_not_replace_account(self) -> None:
        existing = {"email": "person@example.test", "access_token": "old-token"}
        login_result = {"ok": True, "access_token": "new-token", "platform_error": "authorization failed"}
        with patch.object(accounts_api, "_run_batch_login", return_value={"results": [login_result]}), patch.object(
            accounts_api.account_service, "add_account_items"
        ) as add_items, self.assertRaises(HTTPException) as raised:
            accounts_api._headless_reauthorize(existing, accounts_api.AccountAPIKeyRequest(
                access_token="old-token", password="one-time-password"
            ))

        self.assertEqual(getattr(raised.exception, "status_code", None), 400)
        self.assertIn("Platform 授权失败", str(getattr(raised.exception, "detail", "")))
        add_items.assert_not_called()


class AccountImportTest(unittest.TestCase):
    def setUp(self) -> None:
        app = FastAPI()
        app.include_router(accounts_api.create_router())
        self.client = TestClient(app)
        self.billing_schedule = patch.object(accounts_api.recharge_automation, "schedule").start()
        self.api_key_schedule = patch.object(accounts_api.api_key_automation, "schedule").start()
        self.addCleanup(patch.stopall)

    def test_failed_login_is_listed_without_remote_refresh_or_key_import(self) -> None:
        payload = {
            "email": "failed@example.test",
            "access_token": "batch-login-failed:failed@example.test",
            "login_failed": True,
            "source_type": "batch-login-failed",
            "status": "异常",
            "last_refresh_error": "账号需要身份验证器验证码",
        }
        with patch.object(accounts_api, "require_admin"), patch.object(
            accounts_api.account_service, "list_accounts", return_value=[]
        ), patch.object(
            accounts_api.account_service, "add_account_items", return_value={"added": 1, "skipped": 0, "items": []}
        ) as add_items, patch.object(
            accounts_api.account_service, "refresh_accounts"
        ) as refresh_accounts, patch.object(
            accounts_api.openai_api_key_service, "import_credentials"
        ) as import_credentials:
            response = self.client.post("/api/accounts", json={
                "tokens": [], "accounts": [payload], "refresh": True, "return_items": False,
            })

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["added"], 1)
        self.assertTrue(add_items.call_args.args[0][0]["login_failed"])
        refresh_accounts.assert_not_called()
        import_credentials.assert_not_called()
        self.billing_schedule.assert_not_called()
        self.api_key_schedule.assert_not_called()

    def test_failed_login_is_excluded_from_manual_refresh(self) -> None:
        with patch.object(
            accounts_api.account_service, "get_account", return_value={"login_failed": True}
        ), patch.object(
            accounts_api.account_service, "list_accounts", return_value=[]
        ), patch.object(
            accounts_api.account_service, "fetch_remote_info"
        ) as fetch_remote_info:
            result = accounts_api.account_service.refresh_accounts([
                "batch-login-failed:failed@example.test"
            ])

        self.assertEqual(result["refreshed"], 0)
        self.assertEqual(result["errors"], [])
        fetch_remote_info.assert_not_called()

    def test_skip_duplicate_preserves_existing_account(self) -> None:
        existing = {"email": "person@example.test", "access_token": "old-token", "type": "Plus"}
        incoming = {"email": "person@example.test", "access_token": "new-token", "type": "Pro"}
        with patch.object(accounts_api, "require_admin"), patch.object(
            accounts_api.account_service, "list_accounts", return_value=[existing]
        ), patch.object(
            accounts_api.account_service, "add_account_items"
        ) as add_items, patch.object(
            accounts_api.account_service, "refresh_accounts"
        ) as refresh_accounts, patch.object(
            accounts_api.openai_api_key_service, "import_credentials"
        ) as import_credentials:
            response = self.client.post("/api/accounts", json={
                "tokens": [], "accounts": [incoming], "refresh": True, "return_items": False,
                "duplicate_mode": "skip",
            })

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["added"], 0)
        self.assertEqual(response.json()["skipped"], 1)
        add_items.assert_not_called()
        refresh_accounts.assert_not_called()
        import_credentials.assert_not_called()
        self.billing_schedule.assert_not_called()
        self.api_key_schedule.assert_not_called()

    def test_overwrite_duplicate_replaces_old_token(self) -> None:
        existing = {"email": "person@example.test", "access_token": "old-token", "type": "Plus"}
        incoming = {"email": "person@example.test", "access_token": "new-token", "type": "Pro"}
        with patch.object(accounts_api, "require_admin"), patch.object(
            accounts_api.account_service, "list_accounts", return_value=[existing]
        ), patch.object(
            accounts_api.account_service, "add_account_items", return_value={"added": 1, "skipped": 0, "items": []}
        ) as add_items, patch.object(
            accounts_api.account_service, "delete_accounts", return_value={"removed": 1}
        ) as delete_accounts, patch.object(
            accounts_api.openai_api_key_service, "import_credentials"
        ):
            response = self.client.post("/api/accounts", json={
                "tokens": [], "accounts": [incoming], "refresh": False, "return_items": False,
                "duplicate_mode": "overwrite",
            })

        self.assertEqual(response.status_code, 200)
        self.assertEqual(add_items.call_args.args[0][0]["access_token"], "new-token")
        delete_accounts.assert_called_once_with(["old-token"], return_items=False, archive=False)
        self.billing_schedule.assert_called_once_with("new-token")
        self.api_key_schedule.assert_called_once_with("new-token")


if __name__ == "__main__":
    unittest.main()
