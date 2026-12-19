import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from api import accounts


class DirectoryQueryTest(unittest.TestCase):
    def setUp(self):
        app = FastAPI()
        app.include_router(accounts.create_router())
        self.client = TestClient(app)
        self.rows = [
            {"profile_id": "a", "email": "a@example.test", "created_at": "2026-01-01 00:00:00", "status": "正常"},
            {"profile_id": "b", "email": "B@example.test", "created_at": "2026-01-01T08:00:59.999+08:00",
             "status": "禁用", "group_id": "g", "password": "private", "access_token": "private",
             "refresh_token": "private", "api_key": "private", "proxy": "private"},
            {"profile_id": "c", "email": "ca@example.test", "created_at": "2026-01-01T00:01:00Z"},
            {"profile_id": "d", "email": "no-date@example.test", "created_at": "bad"},
        ]
        self.start = int(datetime(2026, 1, 1, tzinfo=timezone.utc).timestamp())
        for owner, method, value in (
            (accounts, "require_admin", None),
            (accounts.account_service, "list_accounts", self.rows),
            (accounts.openai_api_key_service, "directory_summaries", {}),
        ):
            mock = patch.object(owner, method, return_value=value)
            mock.start()
            self.addCleanup(mock.stop)

    def search(self, **body):
        response = self.client.post("/api/accounts/search", json=body)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        return response.json()

    def test_emails_are_exact_deduplicated_and_counted_before_paging(self):
        params = dict(emails=[" b@example.test ", "A@example.test", "B@example.test", "absent@example.test"])
        page = self.search(**params, page_size=1)
        self.assertEqual(page["total"], 2)
        self.assertEqual(page["all_total"], 4)
        self.assertEqual(page["batch"], {"matched": 2, "total": 3, "unmatched": ["absent@example.test"]})
        self.assertEqual(page["items"][0]["profile_id"], "b")
        self.assertEqual(self.search(**params, page=2, page_size=1)["items"][0]["profile_id"], "a")
        self.assertEqual(self.search(emails=["a@example.test"])["total"], 1)
        self.assertEqual(self.search(**params, group_id="g", status="disabled")["total"], 1)
        self.assertEqual(self.search(**params, keyword="no-date")["total"], 0)
        self.assertEqual(self.search(**params, sort_by="created_at", sort_order="asc")["items"][0]["profile_id"], "a")

    def test_time_filter_uses_inclusive_start_and_exclusive_next_minute(self):
        self.rows.append({"profile_id": "e", "created_at": (self.start - 1) * 1000})
        self.rows.append({"profile_id": "f", "created_at": self.start + 20})
        query = dict(created_from=self.start, created_until=self.start + 60)
        self.assertEqual([r["profile_id"] for r in self.search(**query)["items"]], ["a", "b", "f"])
        self.assertEqual(self.search(created_until=self.start)["total"], 1)
        self.assertEqual(self.search(created_from=self.start + 60)["total"], 1)
        self.assertEqual(self.client.get("/api/accounts", params=query).json()["total"], 3)
        self.assertEqual(self.search(**query, emails=["ca@example.test"])["batch"]["matched"], 0)

    def test_export_matches_filters_sort_and_selected_ids_without_secrets(self):
        query = dict(emails=["a@example.test", "b@example.test", "ca@example.test"],
                     created_until=self.start + 60, sort_by="created_at", sort_order="desc")
        path = "/api/accounts/profile-export"
        response = self.client.post(path, json={**query, "scope": "filtered"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertNotIn("private", response.text)
        self.assertEqual(set(response.json()["items"][0]), {"email", "account_id", "user_id", "type"})
        self.assertEqual([r["email"] for r in response.json()["items"]], ["B@example.test", "a@example.test"])
        selected = {**query, "scope": "selected", "profile_ids": ["b", "b"]}
        self.assertEqual([r["email"] for r in self.client.post(path, json=selected).json()["items"]], ["B@example.test"])
        self.rows.pop(1)
        self.assertEqual(self.client.post(path, json=selected).status_code, 409)

    def test_export_all_is_not_limited_by_page_size(self):
        self.rows[:] = [{"profile_id": str(i), "email": f"{i}@example.test"} for i in range(512)]
        self.assertEqual(len(self.search()["items"]), 500)
        response = self.client.post("/api/accounts/profile-export", json={"scope": "filtered"})
        self.assertEqual(len(response.json()["items"]), 512)

    def test_bad_input_cannot_broaden_a_selection(self):
        for body in ({"emails": []}, {"emails": [" "]}, {"emails": ["one@a two@b"]},
                     {"created_from": 20, "created_until": 10}, {"page_size": 501}):
            self.assertEqual(self.client.post("/api/accounts/search", json=body).status_code, 422)
        for body in ({}, {"scope": "selected"}, {"scope": "selected", "profile_ids": []},
                     {"scope": "filtered", "profile_ids": ["a"]}):
            self.assertEqual(self.client.post("/api/accounts/profile-export", json=body).status_code, 422)
        with patch.object(accounts, "require_admin", side_effect=HTTPException(403)):
            for route in ("profile-export", "search", "key-export"):
                self.assertEqual(self.client.post("/api/accounts/" + route, json={"scope": "filtered"}).status_code, 403)
