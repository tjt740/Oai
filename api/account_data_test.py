from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from api import account_data, accounts
from services.account_service import AccountService
from services.config import config
from services.storage.json_storage import JSONStorageBackend


class AccountDataTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = JSONStorageBackend(Path(directory.name) / "accounts.json")
        self.pool = AccountService(self.store)
        self.enterContext(patch.object(account_data, "account_service", self.pool))
        self.enterContext(patch.object(accounts, "account_service", self.pool))
        self.enterContext(patch("services.account_service.log_service.add"))
        self.groups = [{"id": "parent", "name": "公司"}, {"id": "child", "name": "员工", "parent_id": "parent"}]
        self.enterContext(patch.object(config, "get", return_value={"account_groups": self.groups}))
        self.enterContext(patch.dict("os.environ", {"CHATGPT2API_AUTH_KEY": "test-admin"}))
        app = FastAPI()
        app.include_router(account_data.create_router())
        app.include_router(accounts.create_router())
        self.client = TestClient(app, headers={"Authorization": "Bearer test-admin"})
        self.url = "/api/account-data"
        self.pool.add_account_items([
            {"access_token": "secret-a", "email": "alice@example.com", "username": "Alice_123", "type": "plus",
             "source_type": "oauth_login", "created_at": "2026-09-20 16:00:00", "created_by_admin": "owner",
             "user_id": "acct-1", "group_id": "child", "password": "secret-password", "client_id": "client",
             "login_socks5": "socks5://user:secret-proxy@host.test:1080", "refresh_token": "secret-refresh",
             "cookie_header": "secret-cookie", "platform_access_token": "secret-platform", "api_key": "secret-key"},
            {"access_token": "secret-b", "email": "bob@example.com", "status": "禁用",
             "created_at": "2026-09-21T16:00:00Z", "created_by_admin": ""},
            {"access_token": "secret-c", "email": "bob-2@example.com", "created_by_admin": "",
             "created_at": "2026-09-21T23:59:59+08:00"},
            {"access_token": "secret-d", "email": "d@example.com", "status": "正常", "invalid_count": 1},
        ])

    def query(self, **params):
        response = self.client.post(self.url, json=params)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("no-store", response.headers["cache-control"])
        self.assertNotIn("secret-", response.text)
        return response.json()

    def test_beijing_dates_group_chain_and_combined_filters(self):
        data = self.query()
        self.assertEqual(data["total"], 2)
        self.assertIn({"value": "child", "label": "公司 / 员工"}, data["filters"]["groups"])
        result = self.query(search="ICE_12", owner="owner", group_id="parent", auth_type="oauth",
                            start_date="2026-09-21", end_date="2026-09-21")
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["items"][0]["created_at"], "2026-09-21 00:00:00")
        self.assertEqual(self.query(status="all", end_date="2026-09-21", owner="", group_id="")["total"], 1)
        self.assertEqual(self.query(status="abnormal")["items"][0]["email"], "d@example.com")
        self.assertEqual(self.query(search="ACCT-1")["total"], 1)
        self.assertEqual(self.client.post(self.url, json={"start_date": "2026-01-02", "end_date": "2026-01-01"}).status_code, 400)

    def test_batch_preserves_input_order_and_filters_across_pages(self):
        search = "BOB@example.com\\alice@example.com，bob@example.com；D@example.com、Missing@example.com"
        result = self.query(search=search)
        self.assertEqual([row["email"] for row in result["items"]], ["bob@example.com", "alice@example.com", "d@example.com"])
        self.assertEqual(result["batch"], {"matched": 3, "total": 4, "unmatched": ["Missing@example.com"]})
        self.assertEqual(self.query(search=search, status="normal")["batch"]["matched"], 1)
        self.assertEqual(self.query(search=search, page_size=1, page=2)["items"][0], result["items"][1])
        self.assertEqual(self.query(search=search, page_size=1, page=100)["page"], 3)
        huge = "\n".join(f"{i}@example.com" for i in range(10001))
        self.assertEqual(self.client.post(self.url, json={"search": huge}).status_code, 400)
        self.assertEqual(self.query(search=huge.split("\n", 1)[1], page_size=10000)["batch"]["total"], 10000)

    def test_detail_and_copy_are_admin_only_fresh_and_redacted(self):
        first, second = [row["id"] for row in self.query()["items"]]
        self.pool.update_account("secret-a", {"type": "team"})
        detail = self.client.get(f"{self.url}/{second}")
        self.assertEqual(detail.json()["login_socks5"], "host.test:1080")
        self.assertTrue(detail.json()["has_refresh_token"])
        self.assertIn("no-store", detail.headers["cache-control"])
        self.assertNotIn("secret-", detail.text)
        copied = self.client.post(self.url + "/copy", json={"ids": [second, first, second]})
        self.assertNotIn("secret-", copied.text)
        self.assertIn("no-store", copied.headers["cache-control"])
        self.assertEqual([row["id"] for row in copied.json()["items"]], [second, first])
        self.assertEqual(copied.json()["items"][0]["type"], "team")
        self.assertEqual(self.client.post(self.url + "/copy", json={"ids": [first, "unknown"]}).status_code, 404)
        with patch("api.support.auth_service.authenticate", return_value={"role": "user"}):
            self.client.headers["Authorization"] = "Bearer regular-user"
            self.assertEqual(self.client.post(self.url, json={}).status_code, 403)
            self.assertEqual(self.client.get(f"{self.url}/{second}").status_code, 403)
            self.assertEqual(self.client.post(self.url + "/copy", json={"ids": [first]}).status_code, 403)

    def test_archive_survives_restart_and_reimport_without_live_credentials(self):
        item = self.pool.get_account("secret-a")
        self.pool.delete_accounts(["secret-a", "secret-b"])
        self.assertNotIn(b"secret-", self.pool._archive.path.read_bytes())
        self.groups.clear()
        pool = AccountService(self.store)
        self.assertIsNone(pool.get_account("secret-a"))
        pool.add_account_items([{**item, "created_at": "2026-11-01 00:00:00"}])
        with patch.object(account_data, "account_service", pool):
            result = self.query(search="Alice@example.com bob@example.com")
            self.assertEqual(result["batch"]["matched"], 2)
            self.assertEqual(result["total"], 3)
            current, archived, disabled = result["items"]
            self.assertNotEqual(current["id"], archived["id"])
            self.assertFalse(current["deleted_at"])
            self.assertTrue(archived["deleted_at"])
            self.assertEqual(archived["group_path"][-1]["name"], "员工")
            self.assertEqual(disabled["status_category"], "disabled")
            self.assertEqual(self.query(group_id="parent")["total"], 1)
            self.assertTrue(self.client.get(f'{self.url}/{archived["id"]}').json()["deleted_at"])
            self.assertEqual(self.client.post(self.url + "/copy", json={"ids": [archived["id"]]}).status_code, 200)

    def test_failed_storage_write_rolls_back_archive_and_pool(self):
        with patch.object(self.store, "save_accounts", side_effect=OSError("storage offline")):
            with self.assertRaises(OSError):
                self.pool.delete_accounts(["secret-a"])
        self.assertEqual(self.pool._archive.read(), [])
        self.assertIsNotNone(self.pool.get_account("secret-a"))

    def test_replacement_is_not_deletion_and_manual_creation_records_owner(self):
        body = {"accounts": [{"email": "alice@example.com", "access_token": "new", "created_by_admin": "other"}],
                "tokens": ["other-token"], "refresh": False, "return_items": False}
        with patch.object(accounts.openai_api_key_service, "import_credentials"), patch.object(
            accounts, "require_admin", return_value={"name": "operator"}
        ):
            self.assertEqual(self.client.post("/api/accounts", json=body).status_code, 200)
        self.assertEqual(self.pool._archive.read(), [])
        self.assertEqual(self.query(search="alice")["items"][0]["created_by_admin"], "owner")
        self.assertEqual(self.query(owner="operator")["total"], 1)
