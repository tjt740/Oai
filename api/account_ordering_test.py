import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

import api.accounts as directory


class AccountOrderingTest(unittest.TestCase):
    def setUp(self):
        app = FastAPI()
        app.include_router(directory.create_router())
        self.client = TestClient(app)
        self.rows = [
            {"email": "unknown@example.test", "created_at": "bad date"},
            {"email": "zero@example.test", "created_at": 1735689600000},
            {"email": "small@example.test", "created_at": "2025-01-01T05:00:00+08:00"},
            {"email": "equal@example.test", "created_at": 1735689600},
            {"email": "large@example.test", "created_at": "2025-01-02 00:00:00"},
        ]
        self.records = {
            "email:zero@example.test": {"balance": 0, "total_granted": 50, "total_used": 50},
            "email:small@example.test": {"balance": 2.5, "total_granted": 5, "total_used": 2.5},
            "email:equal@example.test": {"balance": 2.5},
            "email:large@example.test": {"balance": 10, "total_granted": 10, "total_used": 0},
        }
        self.enterContext(patch.object(directory, "require_admin"))
        self.enterContext(patch.object(directory.account_service, "list_accounts", return_value=self.rows))
        self.read = self.enterContext(patch.object(directory.openai_api_key_service, "_read", return_value=self.records))

    def names(self, **params):
        response = self.client.get("/api/accounts", params=params)
        self.assertEqual(response.status_code, 200)
        return [item["email"].split("@")[0] for item in response.json()["items"]]

    def test_numeric_order_preserves_ties_and_places_unknowns_last(self):
        self.assertEqual(self.names(), ["unknown", "zero", "small", "equal", "large"])
        self.assertEqual(self.names(sort_by="api_balance"), ["large", "small", "equal", "zero", "unknown"])
        self.assertEqual(self.names(sort_by="api_balance", sort_order="asc"), ["zero", "small", "equal", "large", "unknown"])
        self.assertEqual(self.names(sort_by="api_quota"), ["zero", "large", "small", "unknown", "equal"])
        self.assertEqual(self.names(sort_by="api_used"), ["zero", "small", "large", "unknown", "equal"])

    def test_overview_filters_include_partial_records_before_pagination(self):
        self.records["email:equal@example.test"]["api_key"] = "fixture"
        self.assertEqual(self.names(api_missing="key"), ["unknown", "zero", "small", "large"])
        self.assertEqual(self.names(api_missing="balance"), ["unknown"])
        self.assertEqual(self.names(api_missing="total_granted"), ["unknown", "equal"])
        self.assertEqual(self.names(api_missing="total_used", page_size=1, page=2), ["equal"])
        self.assertEqual(self.client.get("/api/accounts", params={"api_missing": "other"}).status_code, 422)

        filters = {"api_missing": "total_used", "emails": ["large@example.test", "equal@example.test"]}
        for route in ("search", "profile-export", "key-export"):
            with self.subTest(route=route):
                body = {**filters, "scope": "filtered"} if route == "profile-export" else filters
                result = self.client.post("/api/accounts/" + route, json=body)
                self.assertEqual(result.status_code, 200)
                self.assertEqual([row["email"] for row in result.json()["items"]], ["equal@example.test"])
        self.assertEqual(self.client.post("/api/accounts/key-export", json={"api_missing": "key"}).json()["items"], [])

    def test_sort_after_filter_before_pagination_uses_one_saved_snapshot(self):
        self.rows[2]["group_id"] = "other"
        with patch.object(directory.openai_api_key_service, "refresh") as refresh:
            result = self.client.get("/api/accounts", params={
                "group_id": "__ungrouped__", "sort_by": "api_balance", "page_size": 1, "page": 2,
            }).json()
            self.read.assert_called_once()
            refresh.assert_not_called()
        self.assertEqual((result["total"], result["all_total"]), (4, 5))
        self.assertEqual(result["items"][0]["email"], "equal@example.test")
        self.assertEqual(result["items"][0]["openai_api_key"]["balance"], 2.5)

    def test_time_order_uses_instants_and_latest_payment(self):
        self.assertEqual(self.names(sort_by="created_at"), ["large", "zero", "equal", "small", "unknown"])
        self.rows[1]["recharge_info"] = {
            "latest_subscription": {"paid_at": "2025-01-01T00:00:00Z"},
            "latest_credit": {"paid_at": "2025-01-04T00:00:00Z"},
        }
        self.rows[4]["recharge_info"] = {"latest_subscription": {"paid_at": "2025-01-03T00:00:00Z"}}
        for field in ("recharge_time", "claim_available_at", "claim_countdown"):
            with self.subTest(field=field):
                self.assertEqual(self.names(sort_by=field, sort_order="asc"), ["large", "zero", "unknown", "small", "equal"])

    def test_summary_times_and_no_expiration(self):
        self.records["email:small@example.test"].update(
            api_key="fixture", key_never_expires=True, credit_expires_at="2025-02-01", last_checked_at="2025-01-01")
        self.records["email:large@example.test"].update(
            api_key="fixture", key_expires_at="2025-03-01", credit_expires_at="2025-01-01", last_checked_at="2025-01-03")
        self.assertEqual(self.names(sort_by="key_expiry", sort_order="asc")[:2], ["large", "small"])
        self.assertEqual(self.names(sort_by="key_expiry")[:2], ["small", "large"])
        self.assertEqual(self.names(sort_by="credit_expiry")[:2], ["small", "large"])
        self.assertEqual(self.names(sort_by="last_checked_at")[:2], ["large", "small"])

    def test_unsupported_order_is_rejected(self):
        for params in ({"sort_by": "arbitrary"}, {"sort_by": "api_quota", "sort_order": "unknown"}):
            self.assertEqual(self.client.get("/api/accounts", params=params).status_code, 422)
