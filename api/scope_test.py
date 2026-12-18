"""Regression tests for the account-only console. No network or live logins."""
import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from api.accounts import _account_for_api
from api.app import create_app
from services.account_service import AccountService
from services.openai_backend_api import OpenAIBackendAPI


class AccountScopeTests(unittest.TestCase):
    def test_routes_are_limited_to_account_management(self):
        client = TestClient(create_app())
        paths = client.get("/openapi.json").json()["paths"]
        for path in ("/api/accounts", "/api/batch-login", "/api/accounts/row-summary",
                     "/api/accounts/refresh-key", "/api/accounts/events", "/api/proxy/defaults", "/api/accounts/overview"):
            self.assertIn(path, paths)
        removed = ("/api/runtime-logs", "/api/settings",
                   "/v1/", "/api/register", "/api/checkout", "/api/icloud", "/api/cpa",
                   "/api/sub2api", "/api/dashboard", "/api/monitor", "/api/model-catalog",
                   "/api/accounts/export", "/api/accounts/checkout", "/api/third-party-apps")
        self.assertEqual([p for p in paths if p.startswith(removed)], [])
        self.assertEqual(client.get("/api/accounts").status_code, 401)
        self.assertEqual(client.get("/v1/models").status_code, 404)
        self.assertEqual(client.get("/api/dashboard").status_code, 404)

    def test_legacy_record_keeps_data_but_exposes_only_current_fields(self):
        storage = Mock()
        storage.load_accounts.return_value = [{
            "access_token": "test-entry", "status": "正常", "quota": 0,
            "image_quota_unknown": True, "checkout_final_url": "unused",
        }]
        service = AccountService(storage)
        row = service.list_accounts()[0]
        with patch("api.accounts.openai_api_key_service.summary_for_account", return_value={"balance": 0}):
            public = _account_for_api(row)
        self.assertEqual(public["status_category"], "normal")
        self.assertEqual(public["openai_api_key"]["balance"], 0)
        for key in ("quota", "image_quota_unknown", "checkout_final_url"):
            self.assertNotIn(key, public)
            self.assertIn(key, row)
        storage.save_accounts.assert_not_called()

    def test_profile_refresh_reads_only_profile_and_plan(self):
        backend = OpenAIBackendAPI.__new__(OpenAIBackendAPI)
        backend.access_token = "local-test"
        backend._get_me = Mock(return_value={"email": "test@example.invalid", "id": "mock"})
        backend._get_default_account = Mock(return_value={"plan_type": "free"})
        result = backend.get_user_info()
        self.assertEqual(result["status"], "正常")
        self.assertEqual(result["type"], "free")
        self.assertNotIn("quota", result)
        backend._get_me.assert_called_once_with()
        backend._get_default_account.assert_called_once_with()
