"""Read-only account statistics and the reduced admin surface."""

import unittest
from datetime import datetime, timedelta
from decimal import Decimal
from unittest.mock import patch

from fastapi.testclient import TestClient

from api.app import create_app
from api.overview import build_overview
from utils.timezone import BEIJING_TZ

NOW = datetime(2026, 12, 18, 0, 0, tzinfo=BEIJING_TZ)


class OverviewTests(unittest.TestCase):
    def test_no_records(self):
        result = build_overview([], {}, NOW)
        self.assertEqual(result["plans"], [])
        self.assertEqual(result["totals"]["amounts"], {})
        self.assertEqual(result["incomplete"], 0)
        self.assertEqual(result["missing"], {"balance": 0, "total_used": 0, "total_granted": 0})
        self.assertEqual(len(result["days"]), 30)
        self.assertEqual(result["days"][0], {"date": "2026-11-19", "count": 0})

    def test_local_calendar_days_statuses_and_partial_amounts(self):
        accounts = [
            {"user_id": "a", "type": "ChatGPT Plus", "status": "正常", "created_at": "2026-12-17T16:00:00Z"},
            {"user_id": "b", "type": "plus", "status": "限流", "created_at": "2026-12-11T16:00:00"},
            {"user_id": "c", "type": "pro", "status": "异常", "created_at": "2026-12-11T15:59:59Z"},
            {"user_id": "d", "type": "Pro_200", "status": "disabled", "created_at": "bad-date"},
            {"user_id": "e", "type": "Free", "created_at": "2026-11-18T15:59:59Z"},
        ]
        records = {
            "user:a": {"balance": 0.1, "total_used": 0.0, "last_checked_at": "2026-12-17T12:00:00Z"},
            "user:b": {"balance": 0.2, "currency": "usd", "total_granted": 10.5},
            "user:c": {"balance": 0, "currency": "EUR"},
            "user:d": {"balance": float("nan"), "total_granted": False},
            "user:removed": {"balance": 1, "has_key": True},
        }
        result = build_overview(accounts, records, NOW)
        totals = result["totals"]
        self.assertEqual([row["plan"] for row in result["plans"]], ["Plus", "Pro 200", "Free"])
        self.assertEqual(
            [totals[k] for k in ("count", "normal", "limited", "abnormal", "disabled")], [5, 2, 1, 1, 1]
        )
        self.assertEqual([totals[k] for k in ("today", "week", "month", "read", "keys")], [1, 2, 3, 3, 0])
        self.assertEqual(
            totals["amounts"]["USD"], {"balance": Decimal("0.3"), "total_used": 0, "total_granted": 10.5}
        )
        self.assertEqual(totals["amounts"]["EUR"], {"balance": 0})
        self.assertEqual(result["missing"], {"balance": 2, "total_granted": 4, "total_used": 4})
        self.assertEqual(result["incomplete"], 5)
        self.assertEqual(result["plans"][-1]["amounts"], {})
        self.assertEqual(totals["last_created"], "2026-12-18 00:00:00")
        self.assertEqual(totals["last_checked"], "2026-12-17 20:00:00")
        self.assertEqual(sum(item["count"] for item in result["days"]), 3)

    def test_expiry_bounds_and_no_assumed_permanence(self):
        accounts, records = [], {}
        for n, days in enumerate((0, 7, 30, 31, None, None)):
            accounts.append({"user_id": str(n)})
            stamp = (NOW + timedelta(days=days)).isoformat() if days is not None else ""
            records[f"user:{n}"] = {
                "has_key": True,
                "key_expires_at": stamp,
                "key_never_expires": n == 5,
                "balance": n,
                "credit_expires_at": stamp,
            }
        expiry = build_overview(accounts, records, NOW)["expiry"]
        self.assertEqual(
            expiry["keys"], {"expired": 1, "week": 1, "month": 1, "later": 1, "permanent": 1, "unknown": 1}
        )
        self.assertEqual(expiry["credits"], {"week": 1, "month": 1, "later": 1, "unknown": 2})

    def test_route_requires_admin_and_does_not_return_identifiers(self):
        client = TestClient(create_app())
        endpoint = "/api/accounts/overview"
        self.assertEqual(client.get(endpoint).status_code, 401)
        with patch("api.support.require_identity", return_value={"role": "user"}):
            self.assertEqual(client.get(endpoint).status_code, 403)
        account = {"email": "private@example.invalid", "type": "private-plan", "access_token": "private-id"}
        with (
            patch("api.support.require_identity", return_value={"role": "admin"}),
            patch("api.overview.account_service.list_accounts", return_value=[account]),
            patch(
                "api.overview.openai_api_key_service._read",
                return_value={
                    "email:private@example.invalid": {"api_key": "private-test", "balance": 0},
                },
            ) as read,
        ):
            response = client.get(endpoint)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["totals"]["keys"], 1)
        self.assertNotIn("private", response.text)
        self.assertIn("no-store", response.headers["Cache-Control"])
        read.assert_called_once_with()

    def test_proxy_defaults_are_scoped(self):
        client = TestClient(create_app())
        path = "/api/proxy/defaults"
        self.assertEqual(client.get(path).status_code, 401)
        values = {"proxy": "direct", "fallback_proxy": ""}
        with patch("api.system.require_admin"), patch("api.system.config") as config:
            config.get_proxy_settings.return_value = values["proxy"]
            config.get_proxy_fallback_settings.return_value = values["fallback_proxy"]
            config.update.return_value = {**values, "unrelated": True}
            self.assertEqual(client.get(path).json(), values)
            self.assertEqual(client.post(path, json={**values, "unrelated": True}).status_code, 422)
            self.assertEqual(client.post(path, json=values).json(), values)
            config.update.assert_called_once_with(values)
